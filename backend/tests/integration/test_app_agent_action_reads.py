"""What a page reads of an App's agent run, on real rows (#3898).

The run's latest answer is its last assistant message, and its results are what its
completed file presentations answered, found by the tool's registry id whatever name
the agent gave it - another run's, another tool's (even one named `present_file`) and
a call that did not complete are left out.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun
from app.db.models.app_task import AppTask, AppTaskEvent
from app.db.models.artifact import Artifact
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.organization import Organization
from app.db.models.resource_grant import Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow
from app.db.models.workflow_run import WorkflowRun
from app.repositories import app_task as task_repo

pytestmark = pytest.mark.anyio

NOW = datetime.now(UTC)


async def _run(db) -> tuple[Conversation, AgentRun]:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    organization = Organization(
        id=uuid.uuid4(),
        name="Acme",
        slug=f"acme-{uuid.uuid4().hex[:8]}",
        created_by_user_id=user.id,
    )
    db.add(organization)
    await db.flush()
    conversation = Conversation(
        id=uuid.uuid4(), user_id=user.id, organization_id=organization.id, title="Task"
    )
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=organization.id,
        owner_user_id=user.id,
        name="Reviewer",
        slug=f"reviewer-{uuid.uuid4().hex[:8]}",
        draft_spec=AgentSpec(name="Reviewer").model_dump(mode="json"),
        visibility=Visibility.PRIVATE.value,
    )
    db.add_all([conversation, agent])
    await db.flush()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=organization.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        status="completed",
        started_at=NOW,
    )
    db.add(run)
    await db.flush()
    return conversation, run


async def _message(
    db,
    conversation: Conversation,
    run: AgentRun | None,
    content: str,
    at: datetime,
    role="assistant",
) -> Message:
    message = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        role=role,
        content=content,
        run_id=None if run is None else run.id,
        created_at=at,
    )
    db.add(message)
    await db.flush()
    return message


async def _call(
    db,
    message: Message,
    tool_id: str | None,
    result: str | None,
    status="completed",
    *,
    name: str | None = None,
    presentation_kind: str | None = None,
    script: list[dict[str, object]] | None = None,
) -> None:
    db.add(
        ToolCall(
            id=uuid.uuid4(),
            message_id=message.id,
            tool_call_id=f"call-{uuid.uuid4().hex[:6]}",
            tool_name=name or tool_id or "mcp_tool",
            tool_id=tool_id,
            presentation_kind=presentation_kind,
            args={},
            result=result,
            status=status,
            started_at=message.created_at,
            script_calls=None if script is None else {"calls": script, "omitted": 0},
        )
    )
    await db.flush()


def _entry(tool_name: str, result: str, outcome: str = "success") -> dict[str, object]:
    return {
        "tool_call_id": f"script-{uuid.uuid4().hex[:6]}",
        "tool_name": tool_name,
        "args": {},
        "result": result,
        "outcome": outcome,
    }


async def test_the_latest_answer_is_the_run_s_last_assistant_message(db) -> None:
    conversation, run = await _run(db)
    _other_conversation, other = await _run(db)
    assert await task_repo.last_answer_of_run(db, run.id) is None
    await _message(db, conversation, run, "Which quarter?", NOW)
    await _message(db, conversation, run, "Q1", NOW + timedelta(seconds=1), role="user")
    await _message(db, conversation, run, "Done: three invoices", NOW + timedelta(seconds=2))
    await _message(db, conversation, None, "Unrelated", NOW + timedelta(seconds=3))
    assert other.id != run.id
    assert await task_repo.last_answer_of_run(db, run.id) == "Done: three invoices"


async def test_a_run_s_results_are_its_completed_present_file_answers(db) -> None:
    conversation, run = await _run(db)
    other_conversation, other = await _run(db)
    said = await _message(db, conversation, run, "Here it is", NOW)
    await _call(db, said, "present_file", '{"first": true}')
    await _call(db, said, "present_file", None)
    await _call(db, said, "present_file", '{"failed": true}', status="failed")
    await _call(db, said, "read_file", '{"not": "a card"}')
    # An MCP server's own `present_file` carries no registry id.
    await _call(db, said, None, '{"mcp": true}', name="present_file")
    later = await _message(db, conversation, run, "And this", NOW + timedelta(seconds=1))
    await _call(db, later, "present_file", '{"second": true}', name="show_result")
    last = await _message(db, conversation, run, "And the sheet", NOW + timedelta(seconds=2))
    await _call(db, last, "present_project_file", '{"third": true}')
    await _call(
        db,
        said,
        None,
        '{"third_party": true}',
        name="agenticos_present_project_file",
        presentation_kind="generic",
    )
    await _call(db, said, None, '{"unmarked": true}', name="agenticos_present_project_file")
    platform = await _message(
        db, conversation, run, "Project file", NOW + timedelta(milliseconds=2500)
    )
    await _call(
        db,
        platform,
        None,
        '{"platform": true}',
        name="agenticos_present_project_file",
        presentation_kind="platform",
    )
    # A `run_code` script's presentations are entries of its row (Codex on #3991).
    scripted = await _message(db, conversation, run, "Both", NOW + timedelta(seconds=3))
    await _call(
        db,
        scripted,
        "run_code",
        "done",
        script=[
            _entry("present_file", '{"fourth": true}'),
            _entry("present_file", '{"refused": true}', outcome="failed"),
            _entry("read_file", '{"not": "a card"}'),
            _entry("present_project_file", '{"fifth": true}'),
        ],
    )
    elsewhere = await _message(db, other_conversation, other, "Theirs", NOW)
    await _call(db, elsewhere, "present_file", '{"theirs": true}')
    assert await task_repo.presented_by_run(db, run.id) == [
        '{"first": true}',
        '{"second": true}',
        '{"third": true}',
        '{"platform": true}',
        '{"fourth": true}',
        '{"fifth": true}',
    ]


async def _task(db, conversation: Conversation, *submitted: str, linked: bool = False) -> AppTask:
    """A task waiting on its agent's question, behind a succeeded workflow run, that
    submitted runs of the kinds named, in that order."""
    organization_id, user_id = conversation.organization_id, conversation.user_id
    app = Artifact(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=user_id,
        name=f"app-{uuid.uuid4().hex[:6]}",
        title="App",
        visibility="private",
    )
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=user_id,
        name="Work",
        slug=f"work-{uuid.uuid4().hex[:6]}",
        visibility="private",
        draft_graph={},
    )
    db.add_all([app, workflow])
    await db.flush()
    task = AppTask(
        id=uuid.uuid4(),
        organization_id=organization_id,
        artifact_id=app.id,
        created_by_user_id=user_id,
        title="Task",
        status="waiting_for_answers",
        conversation_id=conversation.id if linked else None,
    )
    db.add(task)
    await db.flush()
    run_id = uuid.uuid4()
    db.add(
        WorkflowRun(
            id=run_id,
            organization_id=organization_id,
            workflow_id=workflow.id,
            draft_graph_snapshot={},
            mode="test",
            status="succeeded",
            triggered_by="app",
            root_run_id=run_id,
            app_task_id=task.id,
            execution_principal_user_id=user_id,
            started_at=NOW,
        )
    )
    await db.flush()
    for index, kind in enumerate(submitted):
        db.add(
            AppTaskEvent(
                id=uuid.uuid4(),
                organization_id=organization_id,
                task_id=task.id,
                kind="submitted",
                revision=1,
                workflow_run_id=run_id if kind == "workflow" else None,
                details={
                    f"{kind}_id": str(uuid.uuid4()),
                    **({"submission_id": f"submission-{index}"} if kind == "agent" else {}),
                },
                created_at=NOW + timedelta(seconds=index),
            )
        )
    await db.flush()
    return task


async def test_a_task_follows_its_agent_run_only_while_that_was_its_latest(db) -> None:
    conversation, earlier = await _run(db)
    # A run from before the latest submission is not that submission's.
    earlier.created_at = NOW - timedelta(hours=1)
    earlier.status = "failed"
    agent_last = await _task(db, conversation, "workflow", "agent", linked=True)
    workflow_last = await _task(db, conversation, "agent", "workflow", linked=True)
    never_agent = await _task(db, conversation, "workflow")
    await db.flush()

    ids = [agent_last.id, workflow_last.id, never_agent.id]
    # No run since: the status the request gave it stands.
    assert await task_repo.agent_statuses(db, ids) == {agent_last.id: "waiting_for_answers"}
    assert await task_repo.agent_statuses(db, []) == {}

    async def listed(status: str) -> list[uuid.UUID]:
        found, _total = await task_repo.list_visible(
            db,
            organization_id=conversation.organization_id,
            user_id=conversation.user_id,
            project_ids=[],
            statuses=[status],
        )
        return [task.id for task in found]

    assert await listed("waiting_for_answers") == [agent_last.id]

    # Its run waits on a question; the delegate it called, recorded later in the same
    # conversation, is not the task's run (Codex on #3991).
    parent = AgentRun(
        id=uuid.uuid4(),
        organization_id=conversation.organization_id,
        agent_id=earlier.agent_id,
        conversation_id=conversation.id,
        status="awaiting_answer",
        started_at=NOW,
        created_at=NOW + timedelta(seconds=10),
    )
    db.add(parent)
    await db.flush()
    db.add(
        AgentRun(
            id=uuid.uuid4(),
            organization_id=conversation.organization_id,
            agent_id=earlier.agent_id,
            conversation_id=conversation.id,
            parent_run_id=parent.id,
            status="completed",
            started_at=NOW,
            created_at=NOW + timedelta(seconds=11),
        )
    )
    await db.flush()
    assert await task_repo.agent_statuses(db, ids) == {agent_last.id: "waiting_for_answers"}

    # Answered in its conversation, the run ends without the App open.
    parent.status = "completed"
    await db.flush()
    assert await task_repo.agent_statuses(db, ids) == {agent_last.id: "completed"}
    assert agent_last.id in await listed("completed")
    assert await listed("waiting_for_answers") == []


async def test_an_earlier_action_s_run_is_not_the_one_queued_behind_it(db) -> None:
    """Two actions queued together: the first one's run is created after the second
    submission, but before the worker took the second request (Codex on #3991)."""
    conversation, earlier = await _run(db)
    earlier.created_at = NOW - timedelta(hours=1)
    task = await _task(db, conversation, "agent", "agent", linked=True)
    task.status = "queued"
    request = BackgroundJob(
        kind="run-agent",
        pool="agent",
        status="queued",
        max_attempts=2,
        organization_id=conversation.organization_id,
        payload={},
    )
    db.add(request)
    await db.flush()
    latest = (
        await db.execute(
            select(AppTaskEvent)
            .where(AppTaskEvent.task_id == task.id)
            .order_by(AppTaskEvent.created_at.desc())
            .limit(1)
        )
    ).scalar_one()
    latest.details = {**latest.details, "run_request_id": str(request.id)}
    first = AgentRun(
        id=uuid.uuid4(),
        organization_id=conversation.organization_id,
        agent_id=earlier.agent_id,
        conversation_id=conversation.id,
        status="completed",
        started_at=NOW,
        created_at=NOW + timedelta(seconds=5),
    )
    db.add(first)
    await db.flush()

    # Not taken yet: the first action's run is not this request's.
    assert await task_repo.agent_statuses(db, [task.id]) == {task.id: "queued"}

    # Taken after the first run, it failed before it made one of its own.
    request.started_at = NOW + timedelta(seconds=10)
    request.status = "dead"
    task.status = "failed"
    await db.flush()
    assert await task_repo.agent_statuses(db, [task.id]) == {task.id: "failed"}

    # A run it did make is the one that counts.
    db.add(
        AgentRun(
            id=uuid.uuid4(),
            organization_id=conversation.organization_id,
            agent_id=earlier.agent_id,
            conversation_id=conversation.id,
            status="awaiting_answer",
            started_at=NOW,
            created_at=NOW + timedelta(seconds=11),
        )
    )
    await db.flush()
    assert await task_repo.agent_statuses(db, [task.id]) == {task.id: "waiting_for_answers"}


async def test_only_the_latest_submission_names_the_run_that_sets_the_status(db) -> None:
    conversation, _run_row = await _run(db)
    agent_last = await _task(db, conversation, "agent", "workflow", "agent")
    workflow_last = await _task(db, conversation, "agent", "workflow")

    assert await task_repo.latest_submission_id(db, agent_last.id) == "submission-2"
    assert await task_repo.latest_submission_id(db, workflow_last.id) is None
