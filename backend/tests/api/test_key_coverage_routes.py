"""Routes for a dataset's key coverage: wiring, status codes, and refusals passed through."""

import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.key_coverage import CoverageItem, CoverageSource, KeyCoverageReportRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio

OpenClient = Callable[[], AbstractAsyncContextManager[AsyncClient]]

_DATASET = uuid.uuid4()
_AGENT = uuid.uuid4()
_REPORT = KeyCoverageReportRead(
    id=uuid.uuid4(),
    agent_id=_AGENT,
    dataset_id=_DATASET,
    dataset_version=3,
    status="ready",
    items=[
        CoverageItem(
            key="Customer",
            verdict="covered",
            sources=[CoverageSource(kind="context", id=None, name=None)],
            why=None,
        )
    ],
    unseen_sources=1,
    current=True,
    sources_changed=False,
    error=None,
    created_at=datetime(2026, 11, 20, tzinfo=UTC),
    finished_at=datetime(2026, 11, 20, tzinfo=UTC),
)


@pytest.fixture
def service() -> MagicMock:
    stub = MagicMock()
    stub.start = AsyncMock(
        return_value=_REPORT.model_copy(update={"status": "running", "items": []})
    )
    stub.get = AsyncMock(return_value=_REPORT)
    return stub


@pytest.fixture
def client(mock_redis: MagicMock, service: MagicMock) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.OWNER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_key_coverage_service] = lambda: service

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


_URL = f"{settings.API_V1_STR}/datasets/{_DATASET}/key-coverage"


async def test_each_route_answers_with_its_status(client: OpenClient, service: MagicMock) -> None:
    async with client() as http:
        started = await http.post(_URL, json={"agent_id": str(_AGENT)})
        read = await http.get(_URL, params={"agent_id": str(_AGENT)})

    assert (started.status_code, started.json()["status"]) == (202, "running")
    assert read.status_code == 200
    assert read.json()["items"] == [
        {
            "key": "Customer",
            "verdict": "covered",
            "sources": [{"kind": "context", "id": None, "name": None}],
            "why": None,
        }
    ]
    for method in (service.start, service.get):
        assert method.await_args.args[1:] == (_DATASET, _AGENT)


async def test_reading_needs_the_agent(client: OpenClient) -> None:
    async with client() as http:
        answer = await http.get(_URL)

    assert answer.status_code == 422


@pytest.mark.parametrize(
    ("refusal", "status"),
    [
        (BadRequestError(message="Publish the agent first"), 400),
        (NotFoundError(message="Agent not found"), 404),
    ],
)
async def test_a_refusal_reaches_the_caller(
    client: OpenClient, service: MagicMock, refusal: Exception, status: int
) -> None:
    service.start = AsyncMock(side_effect=refusal)

    async with client() as http:
        answer = await http.post(_URL, json={"agent_id": str(_AGENT)})

    assert answer.status_code == status
