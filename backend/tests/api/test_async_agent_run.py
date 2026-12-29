"""What an asynchronous run answers, through the mounted app (#2219).

The `202`, its `Location` and `Preference-Applied` are headers the handler sets
on its own response, so only a request through the app sees them; what the
service queues is `tests/integration/test_api_run_requests.py`'s.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.agent import MAX_RUN_FILES, MAX_RUN_PROMPT_CHARS, RunRequestRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

_AGENT_ID = uuid4()
_QUEUED = RunRequestRead(
    id=uuid4(),
    status="queued",
    conversation_id=uuid4(),
    created_at=datetime(2026, 10, 19, tzinfo=UTC),
    finished_at=None,
    error=None,
    result=None,
)


@asynccontextmanager
async def _client(api_runs: MagicMock) -> AsyncIterator[AsyncClient]:
    context = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.OWNER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.limit_agent_run] = lambda: None
    app.dependency_overrides[deps.get_api_run_service] = lambda: api_runs
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_asking_for_async_queues_the_run_and_points_at_it() -> None:
    api_runs = MagicMock(queue=AsyncMock(return_value=_QUEUED))
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run",
            json={"prompt": "summarise the week"},
            headers={"Prefer": "wait=10, respond-async", "Idempotency-Key": "order-7"},
        )

    assert response.status_code == 202
    assert response.headers["Location"] == f"/api/v1/run-requests/{_QUEUED.id}"
    assert response.headers["Preference-Applied"] == "respond-async"
    assert response.json()["status"] == "queued"
    assert api_runs.queue.await_args.kwargs == {"idempotency_key": "order-7"}


async def test_an_idempotency_key_on_a_synchronous_run_is_refused() -> None:
    api_runs = MagicMock(queue=AsyncMock())
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run",
            json={"prompt": "summarise the week"},
            headers={"Idempotency-Key": "order-7"},
        )

    assert response.status_code == 400
    assert response.json()["error"]["details"] == {"header": "Idempotency-Key"}
    api_runs.queue.assert_not_awaited()


async def test_the_request_is_read_back_from_its_location() -> None:
    api_runs = MagicMock(get=AsyncMock(return_value=_QUEUED))
    async with _client(api_runs) as client:
        response = await client.get(f"/api/v1/run-requests/{_QUEUED.id}")

    assert response.status_code == 200
    assert response.json()["id"] == str(_QUEUED.id)


@pytest.mark.parametrize(
    ("header", "wants"),
    [
        (None, False),
        ("respond-async", True),
        ("Respond-Async", True),
        ("return=minimal, respond-async", True),
        ("respond-async=1", True),
        ("wait=10", False),
        ("respond-asynchronously", False),
    ],
)
def test_the_prefer_header_is_read_as_rfc_7240_tokens(header: str | None, wants: bool) -> None:
    assert deps.prefers_async(header) is wants


@pytest.mark.parametrize(
    "body",
    [
        {"prompt": "x" * (MAX_RUN_PROMPT_CHARS + 1)},
        {"prompt": "hi", "file_ids": [str(uuid4()) for _ in range(MAX_RUN_FILES + 1)]},
    ],
    ids=["prompt", "files"],
)
async def test_a_request_past_the_caps_is_refused_before_anything_is_queued(
    body: dict[str, object],
) -> None:
    """Codex P1 on #2248: an unbounded prompt went into a queued job's JSONB whole."""
    api_runs = MagicMock(queue=AsyncMock(return_value=_QUEUED))
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run", json=body, headers={"Prefer": "respond-async"}
        )

    assert response.status_code == 422
    api_runs.queue.assert_not_awaited()


async def test_a_draft_is_not_queued() -> None:
    """A draft is tried while somebody waits for the answer (#2301)."""
    api_runs = MagicMock(queue=AsyncMock())
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run",
            json={"prompt": "hi", "draft": True},
            headers={"Prefer": "respond-async"},
        )

    assert response.status_code == 400
    assert response.json()["error"]["details"]["fields"][0]["field"] == "draft"
    api_runs.queue.assert_not_awaited()


async def test_a_draft_is_run_as_the_draft() -> None:
    """What `test_agent_draft` asks for: the runner is told to run the draft."""
    run = MagicMock(
        id=uuid4(),
        status="completed",
        cost_usd=0,
        cost_is_partial=False,
        partial_reason=None,
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    runner = MagicMock(
        execute=AsyncMock(return_value=("Hello", run)),
        parked_calls=AsyncMock(return_value=[]),
        parked_questions=AsyncMock(return_value=[]),
    )
    conversations = MagicMock(for_api_run=AsyncMock(return_value=(uuid4(), [])))
    async with _client(MagicMock()) as client:
        app.dependency_overrides[deps.get_agent_runner_service] = lambda: runner
        app.dependency_overrides[deps.get_conversation_service] = lambda: conversations
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run", json={"prompt": "hi", "draft": True}
        )

    assert response.status_code == 200
    assert response.json()["output"] == "Hello"
    assert runner.execute.await_args.kwargs["draft"] is True


@pytest.mark.parametrize("draft", [False, True])
async def test_synchronous_runs_return_real_question_cards_instead_of_declining_them(
    draft: bool,
) -> None:
    from app.agents.ask_user import QuestionItem
    from app.schemas.agent import ParkedQuestion

    run = SimpleNamespace(
        id=uuid4(),
        status="awaiting_answer",
        cost_usd=Decimal("0"),
        cost_is_partial=False,
        partial_reason=None,
        input_tokens=5,
        output_tokens=2,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    question = ParkedQuestion(
        tool_call_id="ask-expert",
        questions=[QuestionItem(question="Who are you?", header="Expert")],
    )
    runner = MagicMock(
        execute=AsyncMock(return_value=("", run)),
        parked_calls=AsyncMock(return_value=[]),
        parked_questions=AsyncMock(return_value=[question]),
    )
    conversation_id = uuid4()
    conversations = MagicMock(for_api_run=AsyncMock(return_value=(conversation_id, [])))
    async with _client(MagicMock()) as client:
        app.dependency_overrides[deps.get_agent_runner_service] = lambda: runner
        app.dependency_overrides[deps.get_conversation_service] = lambda: conversations
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run", json={"prompt": "Interview me", "draft": draft}
        )
    assert response.status_code == 200
    assert runner.execute.await_args.kwargs["parks_questions"] is True
    assert runner.execute.await_args.kwargs["draft"] is draft
    assert response.json()["status"] == "awaiting_answer"
    assert response.json()["questions"][0]["tool_call_id"] == "ask-expert"
    assert response.json()["questions"][0]["questions"][0]["question"] == "Who are you?"


async def test_steer_accepts_one_text_delivery_and_returns_its_poll_location() -> None:
    api_runs = MagicMock(queue=AsyncMock(return_value=_QUEUED))
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run",
            json={
                "conversation_id": str(_QUEUED.conversation_id),
                "prompt": "Use EU",
                "steer": True,
            },
            headers={"Prefer": "respond-async", "Idempotency-Key": "delivery-7"},
        )

    assert response.status_code == 202
    assert response.headers["Location"] == f"/api/v1/run-requests/{_QUEUED.id}"
    request = api_runs.queue.await_args.args[2]
    assert request.steer and request.conversation_id == _QUEUED.conversation_id
    assert api_runs.queue.await_args.kwargs == {"idempotency_key": "delivery-7"}


@pytest.mark.parametrize(
    ("asynchronous", "fields", "invalid"),
    [
        (False, {"conversation_id": str(_QUEUED.conversation_id)}, "steer"),
        (True, {}, "conversation_id"),
        (
            True,
            {"conversation_id": str(_QUEUED.conversation_id), "file_ids": [str(uuid4())]},
            "file_ids",
        ),
        (True, {"conversation_id": str(_QUEUED.conversation_id), "draft": True}, "draft"),
    ],
)
async def test_unsupported_steering_is_refused_before_dispatch(
    asynchronous: bool, fields: dict[str, object], invalid: str
) -> None:
    api_runs = MagicMock(queue=AsyncMock())
    async with _client(api_runs) as client:
        response = await client.post(
            f"/api/v1/agents/{_AGENT_ID}/run",
            json={"prompt": "Use EU", "steer": True, **fields},
            headers={"Prefer": "respond-async"} if asynchronous else {},
        )

    assert response.status_code == 400
    assert response.json()["error"]["details"]["fields"][0]["field"] == invalid
    api_runs.queue.assert_not_awaited()


async def test_the_run_response_carries_why_a_completed_answer_is_partial() -> None:
    run = SimpleNamespace(
        id=uuid4(),
        status="completed",
        cost_usd=Decimal("0"),
        cost_is_partial=False,
        partial_reason="request_limit",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_write_tokens=0,
    )
    runner = MagicMock(
        execute=AsyncMock(return_value=("Half an answer", run)),
        parked_calls=AsyncMock(return_value=[]),
        parked_questions=AsyncMock(return_value=[]),
    )
    conversations = MagicMock(for_api_run=AsyncMock(return_value=(uuid4(), [])))
    async with _client(MagicMock()) as client:
        app.dependency_overrides[deps.get_agent_runner_service] = lambda: runner
        app.dependency_overrides[deps.get_conversation_service] = lambda: conversations
        partial = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"prompt": "hi"})
        run.partial_reason = None
        whole = await client.post(f"/api/v1/agents/{_AGENT_ID}/run", json={"prompt": "hi"})

    assert partial.json()["partial_reason"] == "request_limit"
    assert "partial_reason" not in whole.json()
