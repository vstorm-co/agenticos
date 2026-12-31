"""Workflow run routes, through the app: the wire contract.

`tests/test_workflow_execution_facade.py` proves what the service does
against a mocked repository; what is left is the handler itself - status
codes, the error envelope, and which routes carry a `require(...)` gate
versus delegate to the service (the `permissions-rbac` skill).
"""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.db.models.resource_grant import Visibility
from app.db.models.workflow import WorkflowStatus
from app.db.models.workflow_run import NodeAttempt, WorkflowRunMode, WorkflowRunStatus
from app.main import app
from app.repositories import workflow_log_entry as workflow_log_repo
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.workflow_approval import StepDecision
from app.schemas.reply_expectation import ReplyExpectation
from app.services.authz import Action
from app.services.authz.types import Credential, Execution, Principal
from app.services.workflow_execution.facade import WorkflowExecutionService, _read
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph

pytestmark = pytest.mark.anyio

_ORGANIZATION_ID = uuid.uuid4()

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]

FACADE_PATH = "app.services.workflow_execution.facade"


def _graph() -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


def _workflow(**overrides: object):
    workflow = MagicMock()
    workflow.id = uuid.uuid4()
    workflow.organization_id = _ORGANIZATION_ID
    workflow.owner_user_id = uuid.uuid4()
    workflow.visibility = Visibility.PRIVATE.value
    workflow.status = WorkflowStatus.PUBLISHED.value
    workflow.current_version_id = uuid.uuid4()
    workflow.live_trigger = "core.input"
    workflow.settings = {}
    workflow.draft_graph = _graph().model_dump(mode="json")
    for field, value in overrides.items():
        setattr(workflow, field, value)
    return workflow


def _run_row(**overrides: object):
    run = MagicMock()
    run.id = uuid.uuid4()
    run.workflow_id = uuid.uuid4()
    run.workflow_version_id = uuid.uuid4()
    run.mode = WorkflowRunMode.REAL.value
    # Started over the API, so it answers in no conversation.
    run.reply_conversation_id = None
    # No agent left it, so nobody is told when it ends.
    run.notify_when_done = False
    run.status = WorkflowRunStatus.RUNNING.value
    run.triggered_by = "api"
    run.budget_limit = None
    run.spent_cost = Decimal("0")
    run.cost_is_partial = False
    run.deadline_at = None
    run.paused_reason = None
    run.error = None
    run.output = None
    run.root_run_id = run.id
    run.causation_run_id = None
    run.parent_node_run_id = None
    run.retry_of_run_id = None
    run.tested_step_node_id = None
    run.depth = 0
    run.started_at = datetime.now(UTC)
    run.ended_at = None
    run.created_at = datetime.now(UTC)
    run.updated_at = None
    run.organization_id = _ORGANIZATION_ID
    run.for_app_task = False
    for field, value in overrides.items():
        setattr(run, field, value)
    return run


def _db() -> MagicMock:
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    return db


def _client_for(role: str) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=_ORGANIZATION_ID,
        active_member_role=role,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
        custom_role_id=None,
        role_perms=None,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_workflow_execution_service] = lambda: (
        WorkflowExecutionService(_db())
    )

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


@pytest.fixture
def owner_client() -> Iterator[OpenClient]:
    yield from _client_for(OrgRoleName.OWNER)


def _url(tail: str = "") -> str:
    return f"{settings.API_V1_STR}/workflow-runs{tail}"


@pytest.fixture(autouse=True)
def _no_dispatch_trigger():
    with patch(
        "app.services.workflow_execution.facade.dispatch_queue.queue_dispatch", new=AsyncMock()
    ):
        yield


class TestQuestionRoutes:
    async def test_waiting_question_listing_routes_to_private_paginated_metadata(self):
        workflow_id, run_id, node_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        metadata = {
            "workflow_id": workflow_id,
            "workflow_run_id": run_id,
            "node_run_id": node_id,
            "workflow_name": "Gather feedback",
            "node_name": "Pick reviewers",
            "asked_at": datetime.now(UTC),
        }
        with patch.object(
            WorkflowExecutionService,
            "list_waiting_questions",
            AsyncMock(return_value={"items": [metadata], "total": 3}),
        ) as read:
            for open_client in _client_for(OrgRoleName.VIEWER):
                async with open_client() as http:
                    response = await http.get(_url("/waiting-questions?skip=2&limit=1"))
        assert response.status_code == 200
        assert response.json()["total"] == 3
        [item] = response.json()["items"]
        assert item["workflow_id"] == str(workflow_id)
        assert item["workflow_run_id"] == str(run_id)
        assert item["node_run_id"] == str(node_id)
        assert item["node_name"] == "Pick reviewers"
        assert read.await_args is not None
        assert read.await_args.kwargs == {"skip": 2, "limit": 1}

    async def test_questions_identify_the_saved_step_and_tool_call(self, owner_client: OpenClient):
        run_id, step_id, agent_run_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        questions = [
            {
                "workflow_run_id": run_id,
                "node_run_id": step_id,
                "agent_run_id": agent_run_id,
                "questions": [
                    {"tool_call_id": "question-1", "questions": [{"question": "Which region?"}]}
                ],
            }
        ]
        with patch.object(
            WorkflowExecutionService, "questions", AsyncMock(return_value=questions)
        ) as read:
            async with owner_client() as http:
                response = await http.get(_url(f"/{run_id}/questions"))
        assert response.status_code == 200
        row = response.json()[0]
        assert row["workflow_run_id"] == str(run_id)
        assert row["node_run_id"] == str(step_id)
        assert row["agent_run_id"] == str(agent_run_id)
        assert row["questions"][0]["tool_call_id"] == "question-1"
        assert read.await_args is not None and read.await_args.args[1] == run_id

    async def test_answer_queues_the_identified_step(self, owner_client: OpenClient):
        run = _run_row()
        step_id = uuid.uuid4()
        responses = {"question-1": [{"answer": "Europe"}]}
        with patch.object(
            WorkflowExecutionService, "answer_questions", AsyncMock(return_value=_read(run))
        ) as answer:
            async with owner_client() as http:
                response = await http.post(
                    _url(f"/{run.id}/nodes/{step_id}/answers"), json={"responses": responses}
                )
        assert response.status_code == 200
        assert response.json()["id"] == str(run.id)
        assert answer.await_args is not None
        assert answer.await_args.args[1:] == (run.id, step_id, responses)

    @pytest.mark.parametrize("operation", ["read", "answer"])
    async def test_foreign_runs_are_absent(self, owner_client: OpenClient, operation: str):
        run_id, step_id = uuid.uuid4(), uuid.uuid4()
        method = "questions" if operation == "read" else "answer_questions"
        with patch.object(
            WorkflowExecutionService,
            method,
            AsyncMock(side_effect=NotFoundError(message="Workflow run not found")),
        ):
            async with owner_client() as http:
                response = (
                    await http.get(_url(f"/{run_id}/questions"))
                    if operation == "read"
                    else await http.post(
                        _url(f"/{run_id}/nodes/{step_id}/answers"),
                        json={"responses": {"question-1": [{"answer": "Europe"}]}},
                    )
                )
        assert response.status_code == 404

    async def test_stale_answers_return_the_service_refusal(self, owner_client: OpenClient):
        with patch.object(
            WorkflowExecutionService,
            "answer_questions",
            AsyncMock(side_effect=BadRequestError(message="This run is not waiting for an answer")),
        ):
            async with owner_client() as http:
                response = await http.post(
                    _url(f"/{uuid.uuid4()}/nodes/{uuid.uuid4()}/answers"),
                    json={"responses": {"old-question": [{"answer": "Europe"}]}},
                )
        assert response.status_code == 400
        assert response.json()["error"]["message"] == "This run is not waiting for an answer"

    async def test_an_empty_answer_batch_is_rejected(self, owner_client: OpenClient):
        async with owner_client() as http:
            response = await http.post(
                _url(f"/{uuid.uuid4()}/nodes/{uuid.uuid4()}/answers"), json={"responses": {}}
            )
        assert response.status_code == 422


class TestReplyExpectationRoute:
    async def test_put_delegates_typed_private_criteria(self, owner_client: OpenClient):
        now = datetime.now(UTC)
        expectation = ReplyExpectation(
            provider="google",
            connection_id=uuid.uuid4(),
            authorization_generation=uuid.uuid4(),
            thread_id="thread",
            expected_sender="a@example.com",
            not_before=now,
            deadline=now + timedelta(hours=1),
            paused=True,
        )
        run_id, step_id = uuid.uuid4(), uuid.uuid4()
        body = expectation.model_dump(
            mode="json",
            exclude={"provider", "connection_id", "authorization_generation", "mailbox", "kind"},
        )
        body["review_mailbox"] = False
        with patch.object(
            WorkflowExecutionService, "edit_reply_expectation", AsyncMock(return_value=expectation)
        ) as edit:
            async with owner_client() as http:
                response = await http.put(
                    f"/api/v1/workflow-runs/{run_id}/steps/{step_id}/reply-expectation", json=body
                )
        assert response.status_code == 200
        assert response.json()["paused"] is True
        assert edit.await_args is not None and edit.await_args.args[1:3] == (run_id, step_id)


class TestStartRoute:
    async def test_starting_a_run_answers_201(self, owner_client: OpenClient):
        workflow = _workflow()
        created = _run_row(workflow_id=workflow.id)
        entry_node_run = MagicMock(id=uuid.uuid4())
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_version",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=workflow.current_version_id,
                        graph=_graph().model_dump(mode="json"),
                        budget_limit=None,
                    )
                ),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.inline_result_bytes",
                new=AsyncMock(return_value=0),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock(return_value=created)
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.create_node_run",
                new=AsyncMock(return_value=entry_node_run),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.create_outbox", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=created)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            async with owner_client() as http:
                response = await http.post(_url(), json={"workflow_id": str(workflow.id)})
        assert response.status_code == 201
        assert response.json()["id"] == str(created.id)

    async def test_starting_a_run_over_the_admission_quota_is_429(self, owner_client: OpenClient):
        workflow = _workflow()
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_version",
                new=AsyncMock(
                    return_value=MagicMock(
                        id=workflow.current_version_id,
                        graph=_graph().model_dump(mode="json"),
                        budget_limit=None,
                    )
                ),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.lock_admission", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.sum_reserved_node_work",
                new=AsyncMock(return_value=settings.WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG),
            ),
        ):
            async with owner_client() as http:
                response = await http.post(_url(), json={"workflow_id": str(workflow.id)})
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "WORKFLOW_ADMISSION_QUOTA_EXCEEDED"

    @pytest.mark.security
    async def test_starting_a_run_of_an_unreachable_workflow_is_not_found(
        self, owner_client: OpenClient
    ):
        with patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)):
            async with owner_client() as http:
                response = await http.post(_url(), json={"workflow_id": str(uuid.uuid4())})
        assert response.status_code == 404

    async def test_starting_a_run_with_no_published_version_is_a_409(
        self, owner_client: OpenClient
    ):
        workflow = _workflow(current_version_id=None, status=WorkflowStatus.DRAFT.value)
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
        ):
            async with owner_client() as http:
                response = await http.post(_url(), json={"workflow_id": str(workflow.id)})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "WORKFLOW_NOT_RUNNABLE"


async def test_schema_input_errors_name_nested_request_fields_without_creating_a_run(
    owner_client: OpenClient,
) -> None:
    workflow = _workflow()
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="core.input",
        definition_version=1,
        config={
            "input_schema": {
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"name": {"type": "string"}},
                        },
                    }
                },
            }
        },
        layout=NodePosition(x=0, y=0),
    )
    version = MagicMock(
        id=workflow.current_version_id,
        budget_limit=None,
        graph=WorkflowGraph(entry_node_id=entry.id, nodes=(entry,)).model_dump(mode="json"),
    )
    with (
        patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
        patch(
            f"{FACADE_PATH}.AuthorizationService.authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ),
        patch(f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock()) as create_run,
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(),
                json={
                    "workflow_id": str(workflow.id),
                    "input": {"items": [{"name": {"secret": "private-input-value"}}]},
                },
            )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "WORKFLOW_RUN_INPUT_INVALID"
    assert error["details"]["fields"] == [
        {"field": "input.items.0.name", "message": "Must be of type string"}
    ]
    assert error["details"]["problems"] == [
        {"field": "items.0.name", "message": "Must be of type string", "type": "type"}
    ]
    assert "private-input-value" not in response.text
    create_run.assert_not_awaited()


async def test_a_selected_entry_validates_its_own_contract_instead_of_the_default(
    owner_client: OpenClient,
) -> None:
    workflow = _workflow()
    primary = NodeInstance(
        id=uuid.uuid4(),
        definition_id="core.input",
        definition_version=1,
        config={"input_schema": {"properties": {"code": {"type": "string"}}, "required": ["code"]}},
        layout=NodePosition(x=0, y=0),
    )
    selected = primary.model_copy(
        update={
            "id": uuid.uuid4(),
            "definition_id": "trigger.manual",
            "config": {
                "input_schema": {
                    "properties": {"amount": {"type": "integer"}},
                    "required": ["amount"],
                }
            },
        }
    )
    version = MagicMock(
        id=workflow.current_version_id,
        budget_limit=None,
        graph=WorkflowGraph(entry_node_id=primary.id, nodes=(primary, selected)).model_dump(
            mode="json"
        ),
    )
    with (
        patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
        patch(f"{FACADE_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)),
        patch(
            f"{FACADE_PATH}.AuthorizationService.authorize",
            new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
        ),
        patch(f"{FACADE_PATH}.workflow_run_repo.create_run", new=AsyncMock()) as create_run,
    ):
        async with owner_client() as http:
            response = await http.post(
                _url(),
                json={
                    "workflow_id": str(workflow.id),
                    "entry_node_id": str(selected.id),
                    "input": {"code": "fits only the default"},
                },
            )
    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"] == [
        {"field": "input.amount", "message": "Field required"}
    ]
    create_run.assert_not_awaited()


class TestListRoute:
    """The `workflows:view` gate itself is proven generically by
    `tests/api/test_platform_routes.py`'s `CALLS`-driven sweep, which now
    carries a `GET /workflow-runs` entry - not re-proven here."""

    async def test_listing_answers_the_page(self, owner_client: OpenClient) -> None:
        workflow = _workflow()
        run = _run_row(workflow_id=workflow.id)
        with (
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs",
                new=AsyncMock(return_value=([run], 1)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_by_ids",
                new=AsyncMock(return_value=[workflow]),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.accessible_ids",
                new=AsyncMock(return_value={workflow.id}),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url())
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == str(run.id)
        assert body["items"][0]["can_cancel"] is True
        assert body["items"][0]["causing_run"] is None

    async def test_listing_resolves_one_source_for_multiple_runs(
        self, owner_client: OpenClient
    ) -> None:
        source_id = uuid.uuid4()
        source_workflow = _workflow(name="Change control")
        workflow = _workflow()
        runs = [_run_row(workflow_id=workflow.id, causation_run_id=source_id) for _ in range(2)]
        sources = AsyncMock(return_value={source_id: source_workflow})
        with (
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs",
                new=AsyncMock(return_value=(runs, 2)),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.workflows_for_runs", new=sources),
            patch(
                f"{FACADE_PATH}.workflow_repo.get_by_ids",
                new=AsyncMock(return_value=[workflow, source_workflow]),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.accessible_ids",
                new=AsyncMock(return_value={workflow.id, source_workflow.id}),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url())

        assert response.status_code == 200
        source = {
            "run_id": str(source_id),
            "workflow_id": str(source_workflow.id),
            "workflow_name": "Change control",
        }
        assert [item["causing_run"] for item in response.json()["items"]] == [source, source]
        sources.assert_awaited_once()
        assert sources.await_args.kwargs["run_ids"] == {source_id}

    async def test_listing_passes_the_filters_through(self, owner_client: OpenClient):
        listed = MagicMock(side_effect=workflow_run_repo.list_runs_select)
        with (
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ),
            patch(f"{FACADE_PATH}.workflow_run_repo.list_runs_select", new=listed),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.page_runs",
                new=AsyncMock(return_value=([], 0)),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(
                    _url(),
                    params=[
                        ("status", "failed"),
                        ("status", "cancelled"),
                        ("mode", "test"),
                        ("triggered_by", "webhook"),
                        ("created_after", "2026-09-01T00:00:00Z"),
                    ],
                )
        assert response.status_code == 200
        filters = listed.call_args.kwargs["filters"]
        assert [item.value for item in filters.statuses] == ["failed", "cancelled"]
        assert (filters.mode.value, filters.triggered_by.value) == ("test", "webhook")
        assert filters.created_after.year == 2026 and filters.created_before is None


class TestStartWithFilesRoute:
    async def test_each_file_is_handed_on_for_its_field(self, owner_client: OpenClient):
        run = _run_row()
        start = AsyncMock(return_value=_read(run))
        workflow_id = uuid.uuid4()
        with patch.object(WorkflowExecutionService, "start", new=start):
            async with owner_client() as http:
                response = await http.post(
                    _url("/with-files"),
                    data={
                        "start": f'{{"workflow_id": "{workflow_id}", "mode": "test", '
                        '"input": {"note": "urgent"}}',
                        "fields": ["contract", "annexes"],
                    },
                    files=[
                        ("files", ("c.pdf", b"%PDF", "application/pdf")),
                        ("files", ("a.txt", b"annex", "text/plain")),
                    ],
                )
        assert response.status_code == 201
        assert response.json()["id"] == str(run.id)
        call = start.await_args
        assert call.args[1] == workflow_id
        assert call.kwargs["mode"] == WorkflowRunMode.TEST
        assert call.kwargs["run_input"] == {"note": "urgent"}
        assert [(u.field, u.filename, u.data) for u in call.kwargs["uploads"]] == [
            ("contract", "c.pdf", b"%PDF"),
            ("annexes", "a.txt", b"annex"),
        ]

    @pytest.mark.parametrize(
        ("start", "fields"),
        [
            ("not json", ["contract"]),
            ('{"mode": "real"}', ["contract"]),
            ('{"workflow_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}', ["contract", "annexes"]),
            ('{"workflow_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}', ["Not A Field"]),
        ],
        ids=["not-json", "no-workflow", "more-fields-than-files", "a-field-name-it-refuses"],
    )
    async def test_a_start_that_does_not_parse_or_match_its_files_is_refused(
        self, owner_client: OpenClient, start: str, fields: list[str]
    ):
        begun = AsyncMock()
        with patch.object(WorkflowExecutionService, "start", new=begun):
            async with owner_client() as http:
                response = await http.post(
                    _url("/with-files"),
                    data={"start": start, "fields": fields},
                    files=[("files", ("c.pdf", b"%PDF", "application/pdf"))],
                )
        assert response.status_code == 422
        begun.assert_not_awaited()

    async def test_files_over_the_runs_ceiling_are_refused_before_the_run(
        self, owner_client: OpenClient, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(settings, "WORKFLOW_RUN_MAX_FILE_BYTES", 5)
        begun = AsyncMock()
        with patch.object(WorkflowExecutionService, "start", new=begun):
            async with owner_client() as http:
                response = await http.post(
                    _url("/with-files"),
                    data={"start": f'{{"workflow_id": "{uuid.uuid4()}"}}', "fields": ["a", "b"]},
                    files=[
                        ("files", ("a.txt", b"abc", "text/plain")),
                        ("files", ("b.txt", b"def", "text/plain")),
                    ],
                )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "FILE_QUOTA_EXCEEDED"
        begun.assert_not_awaited()


class TestRetryRoute:
    async def test_retrying_answers_the_new_run(self, owner_client: OpenClient):
        run = _run_row()
        retry = AsyncMock(return_value=_read(run))
        with patch.object(WorkflowExecutionService, "retry", new=retry):
            async with owner_client() as http:
                response = await http.post(_url(f"/{run.id}/retry"))
        assert response.status_code == 201
        assert response.json()["id"] == str(run.id)
        assert retry.await_args.args[1] == run.id


class TestGetRoute:
    async def test_getting_one_run(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}"))
        assert response.status_code == 200
        assert response.json()["id"] == str(run.id)

    @pytest.mark.parametrize(("may_edit", "expected"), [(True, True), (False, False)])
    async def test_the_run_says_whether_the_caller_may_cancel_it(
        self, owner_client: OpenClient, may_edit: bool, expected: bool
    ):
        # Someone other than the starter, who holds the run permission only.
        run = _run_row(execution_principal_user_id=uuid.uuid4())
        workflow = _workflow(id=run.workflow_id)

        async def _access(principal, action, target) -> SimpleNamespace:
            from app.services.authz import Action

            allowed = may_edit if action is Action.WORKFLOWS_EDIT else True
            return SimpleNamespace(allowed=allowed)

        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize", new=AsyncMock(side_effect=_access)
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}"))
        assert response.json()["can_cancel"] is expected

    @pytest.mark.security
    async def test_a_cross_tenant_run_is_not_found(self, owner_client: OpenClient):
        with patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=None)):
            async with owner_client() as http:
                response = await http.get(_url(f"/{uuid.uuid4()}"))
        assert response.status_code == 404


class TestCancelRoute:
    async def test_cancelling_a_live_run(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        cancelled = _run_row(id=run.id, status=WorkflowRunStatus.CANCELLED.value)
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.cleanup.stop_run_work", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_called_run_ids",
                new=AsyncMock(return_value=[]),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.update_run", new=AsyncMock(return_value=cancelled)
            ),
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
        ):
            async with owner_client() as http:
                response = await http.post(_url(f"/{run.id}/cancel"))
        assert response.status_code == 200
        assert response.json()["status"] == "cancelled"

    async def test_cancelling_an_already_terminal_run_is_a_409(self, owner_client: OpenClient):
        run = _run_row(status=WorkflowRunStatus.SUCCEEDED.value)
        workflow = _workflow(id=run.workflow_id)
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
        ):
            async with owner_client() as http:
                response = await http.post(_url(f"/{run.id}/cancel"))
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "WORKFLOW_RUN_TERMINAL"


class TestStopStepAgentRoute:
    """`POST /workflow-runs/{id}/steps/{node_run_id}/stop`."""

    async def _post(self, owner_client: OpenClient, *, attempt_status: str):
        run = _run_row()
        step = MagicMock(id=uuid.uuid4(), workflow_run_id=run.id)
        latest = MagicMock(
            attempt_no=1,
            status=attempt_status,
            agent_run_id=uuid.uuid4(),
            stop_requested_at=None,
        )
        repo = f"{FACADE_PATH}.workflow_run_repo"
        with (
            patch(f"{repo}.get_run", new=AsyncMock(return_value=run)),
            patch(f"{repo}.get_run_for_update", new=AsyncMock(return_value=run)),
            patch(f"{repo}.get_node_run_by_id_for_update", new=AsyncMock(return_value=step)),
            patch(f"{repo}.get_latest_attempt", new=AsyncMock(return_value=latest)),
            patch(f"{repo}.request_attempt_stop", new=AsyncMock()) as asked,
            patch(f"{FACADE_PATH}.events.append", new=AsyncMock()),
            patch(f"{FACADE_PATH}.record_audit", new=AsyncMock()),
            patch(
                f"{FACADE_PATH}.workflow_repo.get",
                new=AsyncMock(return_value=_workflow(id=run.workflow_id)),
            ),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.can_read_workflow_task", new=AsyncMock(return_value=True)),
        ):
            async with owner_client() as http:
                response = await http.post(_url(f"/{run.id}/steps/{step.id}/stop"))
        return response, asked

    async def test_the_stop_is_recorded_and_the_run_goes_on(self, owner_client: OpenClient):
        response, asked = await self._post(owner_client, attempt_status="in_flight")
        assert response.status_code == 200
        assert response.json()["status"] == "running"
        asked.assert_awaited_once()

    async def test_a_step_that_already_settled_is_a_409(self, owner_client: OpenClient):
        response, asked = await self._post(owner_client, attempt_status="completed")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "WORKFLOW_STEP_NOT_STOPPABLE"
        asked.assert_not_awaited()


class TestResolveStepRoute:
    """`POST /workflow-runs/{id}/steps/{node_run_id}/rerun`: who may, and what is refused."""

    def _step(self, run, *, status: str = "needs_attention", run_id: uuid.UUID | None = None):
        return MagicMock(
            id=uuid.uuid4(),
            workflow_run_id=run_id or run.id,
            organization_id=_ORGANIZATION_ID,
            node_instance_id=uuid.uuid4(),
            status=status,
        )

    def _patches(self, run, step, *, workflow=True, access=True, locked=None):
        found = _workflow(id=run.workflow_id) if workflow else None
        return [
            patch(f"{FACADE_PATH}.hold_subject", new=AsyncMock()),
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_run_for_update",
                new=AsyncMock(return_value=run if locked is None else locked),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id",
                new=AsyncMock(return_value=step),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_node_run_by_id_for_update",
                new=AsyncMock(return_value=step),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.get_latest_attempt",
                new=AsyncMock(return_value=MagicMock(attempt_no=1)),
            ),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=found)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=access)),
            ),
            patch(f"{FACADE_PATH}.refresh_run_status", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.record_audit", new=AsyncMock()),
        ]

    async def _post(self, owner_client, run, step, patches, body=None):
        from contextlib import ExitStack

        with ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            async with owner_client() as http:
                return await http.post(
                    _url(f"/{run.id}/steps/{step.id}/rerun"),
                    json=body if body is not None else {"choice": "run_again"},
                )

    async def test_a_step_of_another_organizations_run_is_not_found(self, owner_client):
        run = _run_row()
        step = self._step(run)
        patches = self._patches(run, step)
        patches[1] = patch(
            f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=None)
        )
        response = await self._post(owner_client, run, step, patches)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "WORKFLOW_RUN_NOT_FOUND"

    async def test_a_step_of_another_run_is_not_found(self, owner_client):
        run = _run_row()
        step = self._step(run, run_id=uuid.uuid4())
        response = await self._post(owner_client, run, step, self._patches(run, step))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "WORKFLOW_STEP_NOT_FOUND"

    async def test_a_key_cannot_resolve_a_step_of_a_run_it_cannot_read(self, owner_client):
        run = _run_row(public_origin=False)
        step = self._step(run)
        app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=OrgRoleName.OWNER,
            api_key_id=uuid.uuid4(),
            credential=Credential.API_KEY,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
            custom_role_id=None,
            role_perms=None,
        )
        response = await self._post(owner_client, run, step, self._patches(run, step))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "WORKFLOW_RUN_NOT_FOUND"

    async def test_a_member_who_did_not_start_the_run_is_refused(self, owner_client):
        run = _run_row()
        step = self._step(run)
        patches = [
            *self._patches(run, step),
            patch.object(WorkflowExecutionService, "_may_cancel", AsyncMock(return_value=False)),
        ]
        response = await self._post(owner_client, run, step, patches)
        assert response.status_code == 403

    async def test_a_test_run_needs_edit_to_resolve_a_step(self, owner_client):
        run = _run_row(mode=WorkflowRunMode.TEST.value)
        step = self._step(run)

        async def not_edit(_self, _principal, action, _target):
            from app.services.authz import Action

            return SimpleNamespace(allowed=action is not Action.WORKFLOWS_EDIT)

        patches = [
            *self._patches(run, step),
            patch(f"{FACADE_PATH}.AuthorizationService.authorize", new=not_edit),
            patch.object(WorkflowExecutionService, "_may_cancel", AsyncMock(return_value=True)),
        ]
        response = await self._post(owner_client, run, step, patches)
        assert response.status_code == 403

    async def test_a_step_of_an_ended_run_is_a_409(self, owner_client):
        run = _run_row(status=WorkflowRunStatus.FAILED.value)
        step = self._step(run)
        response = await self._post(owner_client, run, step, self._patches(run, step))
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "WORKFLOW_RUN_TERMINAL"

    async def test_a_step_not_needing_attention_is_a_409(self, owner_client):
        run = _run_row()
        step = self._step(run, status="running")
        response = await self._post(owner_client, run, step, self._patches(run, step))
        assert response.status_code == 409
        body = response.json()["error"]
        assert body["code"] == "WORKFLOW_STEP_NOT_RESOLVABLE"
        assert body["details"]["reason"] == "not_needing_attention"

    async def test_an_unknown_choice_is_a_422(self, owner_client):
        run = _run_row()
        step = self._step(run)
        response = await self._post(
            owner_client, run, step, self._patches(run, step), body={"choice": "ignore_it"}
        )
        assert response.status_code == 422

    async def test_running_a_step_again_answers_the_run(self, owner_client):
        run = _run_row(status=WorkflowRunStatus.NEEDS_ATTENTION.value)
        step = self._step(run)
        patches = [
            *self._patches(run, step),
            patch(
                f"{FACADE_PATH}.dispatcher.resolve_needs_attention",
                new=AsyncMock(return_value=[]),
            ),
        ]
        response = await self._post(owner_client, run, step, patches)
        assert response.status_code == 200
        assert response.json()["id"] == str(run.id)


class TestNodesRoute:
    async def test_listing_a_runs_steps(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        node_run = MagicMock(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="succeeded",
            waiting_reason=None,
            started_at=datetime.now(UTC),
            ended_at=datetime.now(UTC),
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_node_runs_page",
                new=AsyncMock(return_value=([node_run], 1)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_attempts_of", new=AsyncMock(return_value=[])
            ),
            patch(
                f"{FACADE_PATH}.workflow_approval_repo.step_decisions",
                new=AsyncMock(return_value=[]),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/nodes"))
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["status"] == "succeeded" and body["items"][0]["attempts"] == 0
        assert body["items"][0]["approval"] is None

    async def test_a_step_names_its_agent_run_and_the_version_that_answered(
        self, owner_client: OpenClient
    ):
        """One query for the page's agent runs, scoped to the caller's organization."""
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        linked, orphan = uuid.uuid4(), uuid.uuid4()

        def step(agent_run_id: uuid.UUID | None) -> MagicMock:
            return MagicMock(
                id=uuid.uuid4(),
                node_instance_id=uuid.uuid4(),
                scope_path=[],
                status="succeeded",
                waiting_reason=None,
                started_at=datetime.now(UTC),
                ended_at=datetime.now(UTC),
            ), NodeAttempt(
                node_run_id=None,
                attempt_no=1,
                status="completed",
                retry_guarantee="idempotent",
                result={"status": "completed"},
                agent_run_id=agent_run_id,
                cost=0,
            )

        (with_run, attempt_one), (gone, attempt_two), (plain, attempt_three) = (
            step(linked),
            step(orphan),
            step(None),
        )
        attempt_one.node_run_id, attempt_two.node_run_id, attempt_three.node_run_id = (
            with_run.id,
            gone.id,
            plain.id,
        )
        versions = AsyncMock(return_value={linked: 4})
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_node_runs_page",
                new=AsyncMock(return_value=([with_run, gone, plain], 3)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_attempts_of",
                new=AsyncMock(return_value=[attempt_one, attempt_two, attempt_three]),
            ),
            patch(
                f"{FACADE_PATH}.workflow_approval_repo.step_decisions",
                new=AsyncMock(return_value=[]),
            ),
            patch(f"{FACADE_PATH}.agent_run_repo.version_numbers_of", new=versions),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/nodes"))
        assert response.status_code == 200
        items = response.json()["items"]
        assert [(item["agent_run_id"], item["agent_version_number"]) for item in items] == [
            (str(linked), 4),
            (str(orphan), None),
            (None, None),
        ]
        versions.assert_awaited_once()
        assert versions.await_args.kwargs["organization_id"] == _ORGANIZATION_ID
        assert set(versions.await_args.kwargs["run_ids"]) == {linked, orphan}

    async def test_an_approval_step_says_who_decided_and_when(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        decided_at = datetime.now(UTC)
        node_run = MagicMock(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="succeeded",
            waiting_reason=None,
            started_at=decided_at,
            ended_at=decided_at,
        )
        decision = StepDecision(
            node_run_id=node_run.id,
            status="rejected",
            decided_at=decided_at,
            decided_by_name="Ola Nowak",
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_node_runs_page",
                new=AsyncMock(return_value=([node_run], 1)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_attempts_of", new=AsyncMock(return_value=[])
            ),
            patch(
                f"{FACADE_PATH}.workflow_approval_repo.step_decisions",
                new=AsyncMock(return_value=[decision]),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/nodes"))
        assert response.status_code == 200
        assert response.json()["items"][0]["approval"] == {
            "status": "rejected",
            "decided_at": decided_at.isoformat(),
            "decided_by_name": "Ola Nowak",
        }


class TestGraphRoute:
    async def test_a_key_that_may_not_list_members_reads_the_decision_without_its_decider(self):
        """A key scoped to workflows sees that a step was approved, and when - not by whom."""
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        decided_at = datetime.now(UTC)
        node_run = MagicMock(
            id=uuid.uuid4(),
            node_instance_id=uuid.uuid4(),
            scope_path=[],
            status="succeeded",
            waiting_reason=None,
            started_at=decided_at,
            ended_at=decided_at,
        )
        decision = StepDecision(
            node_run_id=node_run.id,
            status="approved",
            decided_at=decided_at,
            decided_by_name="Ola Nowak",
        )
        context = Principal(
            user_id=uuid.uuid4(),
            organization_id=_ORGANIZATION_ID,
            active_member_role=OrgRoleName.OWNER,
            key_scopes=frozenset({Perm.WORKFLOWS_VIEW}),
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
            custom_role_id=None,
            role_perms=None,
        )
        app.dependency_overrides[deps.get_auth_context] = lambda: context
        app.dependency_overrides[deps.get_workflow_execution_service] = lambda: (
            WorkflowExecutionService(_db())
        )
        try:
            with (
                patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
                patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
                patch(
                    f"{FACADE_PATH}.AuthorizationService.authorize",
                    new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
                ),
                patch(
                    f"{FACADE_PATH}.workflow_run_repo.list_node_runs_page",
                    new=AsyncMock(return_value=([node_run], 1)),
                ),
                patch(
                    f"{FACADE_PATH}.workflow_run_repo.list_attempts_of",
                    new=AsyncMock(return_value=[]),
                ),
                patch(
                    f"{FACADE_PATH}.workflow_approval_repo.step_decisions",
                    new=AsyncMock(return_value=[decision]),
                ),
            ):
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as http:
                    response = await http.get(_url(f"/{run.id}/nodes"))
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 200
        assert response.json()["items"][0]["approval"] == {
            "status": "approved",
            "decided_at": decided_at.isoformat(),
            "decided_by_name": None,
        }

    async def test_answering_with_the_graph_a_run_executes(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        entry = uuid.uuid4()
        graph = WorkflowGraph.model_validate(
            {
                "entry_node_id": str(entry),
                "nodes": [
                    {
                        "id": str(entry),
                        "definition_id": "core.input",
                        "definition_version": 1,
                        "layout": {"x": 0, "y": 0},
                    }
                ],
            }
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.dispatcher.resolve_graph", new=AsyncMock(return_value=graph)),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/graph"))
        assert response.status_code == 200
        assert response.json()["graph"]["entry_node_id"] == str(entry)


class TestEventsRoute:
    async def test_listing_events_since_a_cursor(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        event_row = MagicMock(
            id=uuid.uuid4(),
            seq=9,
            kind="node_completed",
            node_run_id=None,
            payload={},
            created_at=datetime.now(UTC),
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_run_repo.list_events_since",
                new=AsyncMock(return_value=[event_row]),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/events"), params={"after": "3"})
        assert response.status_code == 200
        body = response.json()
        assert body["items"][0]["seq"] == 9
        assert body["next_cursor"] == "9"

    async def test_an_invalid_cursor_is_a_400(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(
                    _url(f"/{run.id}/events"), params={"after": "not-a-number"}
                )
        assert response.status_code == 400


class TestFileRoute:
    """A run's file, served - the route over a mocked repository, both ways."""

    async def test_a_run_s_file_downloads_as_an_attachment(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        row = MagicMock(
            id=uuid.uuid4(),
            workflow_run_id=run.id,
            storage_path="p",
            content_type="application/pdf",
            filename="a.pdf",
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_file_repo.get_for_run", new=AsyncMock(return_value=row)),
            patch(
                "app.api.routes.v1.workflow_runs.stored_file_response",
                new=AsyncMock(return_value=Response(content=b"%PDF", media_type="application/pdf")),
            ) as respond,
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/files/{row.id}"))
        assert response.status_code == 200 and response.content == b"%PDF"
        assert respond.await_args.kwargs["attachment_name"] == "a.pdf"
        assert respond.await_args.kwargs["headers"]["X-Content-Type-Options"] == "nosniff"

    @pytest.mark.parametrize("missing", ["row", "bytes"])
    async def test_a_file_the_run_does_not_have_is_404(
        self, owner_client: OpenClient, missing: str
    ):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        row = MagicMock(
            id=uuid.uuid4(),
            workflow_run_id=run.id,
            storage_path="p",
            content_type="text/plain",
            filename=None,
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_file_repo.get_for_run",
                new=AsyncMock(return_value=None if missing == "row" else row),
            ),
            patch(
                "app.api.routes.v1.workflow_runs.stored_file_response",
                new=AsyncMock(return_value=None),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/files/{row.id}"))
        assert response.status_code == 404


class TestFileListRoute:
    async def test_a_run_s_files_are_listed(self, owner_client: OpenClient):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        row = MagicMock(
            id=uuid.uuid4(),
            filename="report.csv",
            content_type="text/csv",
            byte_size=12,
            producing_node_run_id=None,
            created_at=datetime.now(UTC),
        )
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(
                f"{FACADE_PATH}.workflow_file_repo.list_for_run", new=AsyncMock(return_value=[row])
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/files"))
        assert response.status_code == 200
        assert response.json()["items"][0]["filename"] == "report.csv"


def _log_row(**overrides: object):
    row = MagicMock()
    row.id = uuid.uuid4()
    row.workflow_id = uuid.uuid4()
    row.run_id = uuid.uuid4()
    row.node_instance_id = uuid.uuid4()
    row.step_label = "Send the mail"
    row.step_definition_id = None
    row.outcome = "out"
    row.status = "succeeded"
    row.message = "Send the mail → out"
    row.is_test = False
    row.is_pinned = False
    row.created_at = datetime.now(UTC)
    for field, value in overrides.items():
        setattr(row, field, value)
    return row


class TestRunLogsRoute:
    async def test_a_runs_lines_are_listed_and_the_paging_reaches_the_repository(
        self, owner_client: OpenClient
    ):
        run = _run_row()
        workflow = _workflow(id=run.workflow_id)
        listed = AsyncMock(return_value=([_log_row()], 1))
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.list_for_run", new=listed),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/logs?skip=2&limit=5"))
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1 and body["items"][0]["message"] == "Send the mail → out"
        assert (listed.await_args.kwargs["skip"], listed.await_args.kwargs["limit"]) == (2, 5)

    async def test_a_run_the_caller_cannot_reach_answers_404(self, owner_client: OpenClient):
        run = _run_row()
        with (
            patch(f"{FACADE_PATH}.workflow_run_repo.get_run", new=AsyncMock(return_value=run)),
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=_workflow())),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=False)),
            ),
        ):
            async with owner_client() as http:
                response = await http.get(_url(f"/{run.id}/logs"))
        assert response.status_code == 404

    async def test_an_organization_key_may_call_it(self, owner_client: OpenClient):
        from app.api.public_api import is_public_route
        from app.api.routes.v1.workflow_runs import logs_router, router

        by_path = {route.path: route for route in (*router.routes, *logs_router.routes)}
        assert is_public_route(by_path["/{run_id}/nodes"])
        assert is_public_route(by_path["/{run_id}/logs"])
        assert is_public_route(by_path["/{workflow_id}/logs"])
        assert is_public_route(by_path["/{workflow_id}/logs/summary"])


class TestWorkflowLogsRoute:
    def _url(self, workflow_id: uuid.UUID, query: str = "") -> str:
        return f"{settings.API_V1_STR}/workflows/{workflow_id}/logs{query}"

    async def test_a_workflows_log_is_listed_with_its_filters_passed_on(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        step = uuid.uuid4()
        listed = AsyncMock(return_value=([_log_row(is_test=True)], 1))
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.list_for_workflow", new=listed),
        ):
            async with owner_client() as http:
                response = await http.get(
                    self._url(
                        workflow.id,
                        f"?node_instance_id={step}&outcome=error&outcome=out&q=mail&include_test=true"
                        "&from=2026-10-01T00:00:00Z&to=2026-10-02T00:00:00Z&skip=3&limit=10",
                    )
                )
        assert response.status_code == 200
        assert response.json()["items"][0]["is_test"] is True
        filters = listed.await_args.kwargs["filters"]
        assert (filters.node_instance_id, filters.outcome, filters.query) == (
            step,
            ["error", "out"],
            "mail",
        )
        assert filters.include_test is True
        assert filters.created_from == datetime(2026, 10, 1, tzinfo=UTC)
        assert filters.created_to == datetime(2026, 10, 2, tzinfo=UTC)
        assert (listed.await_args.kwargs["skip"], listed.await_args.kwargs["limit"]) == (3, 10)

    async def test_an_outcome_over_its_length_or_too_many_are_refused(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        listed = AsyncMock(return_value=([], 0))
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.list_for_workflow", new=listed),
        ):
            async with owner_client() as http:
                at_cap = await http.get(self._url(workflow.id, f"?outcome={'x' * 256}"))
                too_long = await http.get(self._url(workflow.id, f"?outcome={'x' * 257}"))
                many = await http.get(
                    self._url(workflow.id, "?" + "&".join(f"outcome=p{n}" for n in range(21)))
                )
        assert (at_cap.status_code, too_long.status_code, many.status_code) == (200, 422, 422)
        assert listed.await_count == 1

    async def test_a_run_id_or_its_start_is_passed_on_and_anything_else_is_refused(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        run = uuid.uuid4()
        listed = AsyncMock(return_value=([], 0))
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.list_for_workflow", new=listed),
        ):
            async with owner_client() as http:
                whole = await http.get(self._url(workflow.id, f"?run={run}"))
                dashless = await http.get(self._url(workflow.id, f"?run={run.hex}"))
                start = await http.get(self._url(workflow.id, "?run=3f2a1b9c-4"))
                last = await http.get(self._url(workflow.id, "?run=last"))
                refused = [
                    await http.get(self._url(workflow.id, f"?run={value}"))
                    for value in (
                        "3f2",
                        "xyz123",
                        f"{run}0",
                        "3f2a%25",
                        "3f2a" * 9,
                        "3f2a" * 9 + "-",
                        "3f2a3f2a3f",
                        "3f2a-3f2a3f",
                        "LAST",
                        "last1",
                    )
                ]
        assert whole.status_code == dashless.status_code == start.status_code == 200
        assert last.status_code == 200
        assert [call.kwargs["filters"].run for call in listed.await_args_list] == [
            str(run),
            run.hex,
            "3f2a1b9c-4",
            "last",
        ]
        for response in refused:
            assert response.status_code == 422
            problems = response.json()["error"]["details"]["fields"]
            assert problems == [
                {"field": "run", "message": "A run id, its first 4 or more characters, or last"}
            ]
            assert "pattern" not in response.text
        assert listed.await_count == 4

    async def test_test_runs_are_left_out_unless_asked_for(self, owner_client: OpenClient):
        workflow = _workflow()
        listed = AsyncMock(return_value=([], 0))
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=True)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.list_for_workflow", new=listed),
        ):
            async with owner_client() as http:
                response = await http.get(self._url(workflow.id))
        assert response.status_code == 200
        assert listed.await_args.kwargs["filters"].include_test is False

    async def test_a_workflow_the_caller_cannot_view_answers_404_like_its_runs(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        with (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=False)),
            ),
        ):
            async with owner_client() as http:
                logs = await http.get(self._url(workflow.id))
                runs = await http.get(
                    f"{settings.API_V1_STR}/workflow-runs?workflow_id={workflow.id}"
                )
        assert logs.status_code == runs.status_code == 404

    async def test_a_limit_over_the_page_ceiling_is_refused(self, owner_client: OpenClient):
        async with owner_client() as http:
            response = await http.get(self._url(uuid.uuid4(), "?limit=101"))
        assert response.status_code == 422


class TestWorkflowLogSummaryRoute:
    def _url(self, workflow_id: uuid.UUID, query: str = "") -> str:
        return f"{settings.API_V1_STR}/workflows/{workflow_id}/logs/summary{query}"

    def _patched(self, workflow, counted, access: bool = True):
        return (
            patch(f"{FACADE_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{FACADE_PATH}.AuthorizationService.authorize",
                new=AsyncMock(return_value=SimpleNamespace(allowed=access)),
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.count_by_day", new=counted),
        )

    async def test_every_day_of_the_window_is_counted_and_the_filters_passed_on(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        step = uuid.uuid4()
        today = datetime.now(UTC).date()
        counted = AsyncMock(
            return_value=[
                SimpleNamespace(day=today, outcome="out", lines=3),
                SimpleNamespace(day=today, outcome="error", lines=1),
                SimpleNamespace(day=today - timedelta(days=6), outcome="out", lines=2),
            ]
        )
        first, second, third = self._patched(workflow, counted)
        with first, second, third:
            async with owner_client() as http:
                response = await http.get(
                    self._url(
                        workflow.id,
                        f"?days=7&node_instance_id={step}&outcome=out&outcome=error&q=mail&include_test=true",
                    )
                )
        assert response.status_code == 200
        body = response.json()
        assert (body["days"], body["total"]) == (7, 6)
        assert [day["day"] for day in body["by_day"]] == [
            str(today - timedelta(days=offset)) for offset in range(6, -1, -1)
        ]
        assert body["by_day"][0]["counts"] == {"out": 2}
        assert body["by_day"][1]["counts"] == {}
        assert body["by_day"][-1]["counts"] == {"out": 3, "error": 1}
        kwargs = counted.await_args.kwargs
        assert (kwargs["filters"].node_instance_id, kwargs["filters"].outcome) == (
            step,
            ["out", "error"],
        )
        assert (kwargs["filters"].query, kwargs["filters"].include_test) == ("mail", True)
        assert kwargs["since"] == datetime.combine(
            today - timedelta(days=6), datetime.min.time(), tzinfo=UTC
        )
        assert kwargs["until"] == datetime.combine(
            today + timedelta(days=1), datetime.min.time(), tzinfo=UTC
        )
        assert kwargs["tz"] == "UTC"

    async def test_days_are_those_of_the_time_zone_asked_for(self, owner_client: OpenClient):
        workflow = _workflow()
        zone = ZoneInfo("Pacific/Kiritimati")
        today = datetime.now(zone).date()
        counted = AsyncMock(return_value=[SimpleNamespace(day=today, outcome="out", lines=1)])
        first, second, third = self._patched(workflow, counted)
        with first, second, third:
            async with owner_client() as http:
                response = await http.get(self._url(workflow.id, "?days=7&tz=Pacific/Kiritimati"))
        assert response.status_code == 200
        body = response.json()
        assert body["by_day"][-1] == {"day": str(today), "counts": {"out": 1}}
        kwargs = counted.await_args.kwargs
        assert kwargs["tz"] == "Pacific/Kiritimati"
        assert kwargs["since"] == datetime.combine(
            today - timedelta(days=6), datetime.min.time(), tzinfo=zone
        )
        assert kwargs["until"] == datetime.combine(
            today + timedelta(days=1), datetime.min.time(), tzinfo=zone
        )

    async def test_the_window_defaults_to_thirty_days_and_test_runs_are_left_out(
        self, owner_client: OpenClient
    ):
        workflow = _workflow()
        counted = AsyncMock(return_value=[])
        first, second, third = self._patched(workflow, counted)
        with first, second, third:
            async with owner_client() as http:
                response = await http.get(self._url(workflow.id, f"?run={uuid.uuid4()}"))
        body = response.json()
        assert (body["days"], body["total"], len(body["by_day"])) == (30, 0, 30)
        assert counted.await_args.kwargs["filters"].include_test is False
        assert counted.await_args.kwargs["filters"].run is not None

    async def test_days_outside_the_set_and_a_bad_run_are_refused_naming_the_field(
        self, owner_client: OpenClient
    ):
        counted = AsyncMock(return_value=[])
        first, second, third = self._patched(_workflow(), counted)
        with first, second, third:
            async with owner_client() as http:
                refused = [
                    (field, await http.get(self._url(uuid.uuid4(), query)))
                    for field, query in (
                        ("days", "?days=8"),
                        ("days", "?days=0"),
                        ("days", "?days=365"),
                        ("run", "?run=3f2"),
                        ("tz", "?tz=Mars/Olympus"),
                        ("tz", "?tz=%2E%2E%2Fetc"),
                    )
                ]
        for field, response in refused:
            assert response.status_code == 422
            assert response.json()["error"]["details"]["fields"][0]["field"] == field
        counted.assert_not_awaited()

    async def test_a_workflow_the_caller_cannot_view_answers_404(self, owner_client: OpenClient):
        workflow = _workflow()
        counted = AsyncMock(return_value=[])
        first, second, third = self._patched(workflow, counted, access=False)
        with first, second, third:
            async with owner_client() as http:
                response = await http.get(self._url(workflow.id))
        assert response.status_code == 404
        counted.assert_not_awaited()


class TestRecentLogsRoute:
    def _url(self, query: str = "") -> str:
        return f"{settings.API_V1_STR}/workflow-logs{query}"

    async def test_the_newest_lines_come_with_their_workflow_and_the_last_days_counts(
        self, owner_client: OpenClient
    ):
        row = _log_row()
        listed = AsyncMock(return_value=[(row, "Inbox triage")])
        counted = AsyncMock(return_value={"out": 4, "error": 1})
        counts_select = MagicMock(side_effect=workflow_log_repo.count_recent_by_outcome_select)
        with (
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(side_effect=lambda _p, _a, q: q),
            ) as filter_query,
            patch(f"{FACADE_PATH}.workflow_log_repo.fetch_recent", new=listed),
            patch(
                f"{FACADE_PATH}.workflow_log_repo.count_recent_by_outcome_select",
                new=counts_select,
            ),
            patch(f"{FACADE_PATH}.workflow_log_repo.fetch_counts_by_outcome", new=counted),
        ):
            async with owner_client() as http:
                response = await http.get(self._url("?skip=2&limit=5"))
        assert response.status_code == 200
        body = response.json()
        assert "total" not in body
        assert body["counts"] == {"out": 4, "error": 1}
        assert body["items"][0]["workflow_name"] == "Inbox triage"
        assert body["items"][0]["run_id"] == str(row.run_id)
        assert listed.await_args.kwargs["skip"] == 2
        assert listed.await_args.kwargs["limit"] == 5
        # A role that reaches every workflow is not narrowed past the engine.
        assert filter_query.await_args_list[0].args[1] is Action.WORKFLOWS_VIEW
        window = datetime.now(UTC) - counts_select.call_args.kwargs["since"]
        assert timedelta(hours=23, minutes=59) < window < timedelta(hours=24, minutes=1)

    @pytest.mark.security
    async def test_a_member_is_narrowed_to_the_workflows_they_may_see(
        self, owner_client: OpenClient
    ):
        filtered = object()
        listed = AsyncMock(return_value=[])
        counted = AsyncMock(return_value={})
        with (
            patch(
                f"{FACADE_PATH}.AuthorizationService.filter_query",
                new=AsyncMock(return_value=filtered),
            ) as filter_query,
            patch(f"{FACADE_PATH}.workflow_log_repo.fetch_recent", new=listed),
            patch(f"{FACADE_PATH}.workflow_log_repo.fetch_counts_by_outcome", new=counted),
        ):
            async with owner_client() as http:
                response = await http.get(self._url())
        assert response.status_code == 200
        assert all(call.args[1] is Action.WORKFLOWS_VIEW for call in filter_query.await_args_list)
        assert listed.await_args.args[1] is filtered
        assert counted.await_args.args[1] is filtered

    async def test_a_limit_over_the_page_ceiling_is_refused(self, owner_client: OpenClient):
        async with owner_client() as http:
            response = await http.get(self._url("?limit=101"))
        assert response.status_code == 422

    @pytest.mark.security
    async def test_a_role_without_workflows_view_is_refused(self):
        for open_client in _client_for("no-such-role"):
            async with open_client() as http:
                response = await http.get(self._url())
            assert response.status_code == 403

    async def test_the_route_is_public(self):
        from app.api.public_api import is_public_route
        from app.api.routes.v1.workflow_runs import org_logs_router

        assert is_public_route(org_logs_router.routes[0])
